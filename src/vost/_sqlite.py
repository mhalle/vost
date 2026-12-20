"""Optional single-file SQLite storage via dulwich-sqlite.

A store whose path ends in ``.db``, ``.sqlite`` or ``.sqlite3`` (or an
existing file that is a SQLite database) is opened with
``dulwich_sqlite.SqliteRepo`` instead of a bare git directory.  Everything
above the dulwich repo object (FS, batch, copy/sync, notes, CLI) is shared.
"""

from __future__ import annotations

import os

SQLITE_SUFFIXES = (".db", ".sqlite", ".sqlite3")
_SQLITE_MAGIC = b"SQLite format 3\x00"

_INSTALL_HINT = (
    "SQLite-backed stores need the dulwich-sqlite package: "
    "pip install 'vost[sqlite]'"
)


def is_sqlite_path(path: str | os.PathLike[str]) -> bool:
    """True if *path* names (or should be created as) a SQLite store."""
    p = os.fspath(path)
    if os.path.isdir(p):
        return False
    if os.path.isfile(p):
        try:
            with open(p, "rb") as f:
                return f.read(len(_SQLITE_MAGIC)) == _SQLITE_MAGIC
        except OSError:
            return False
    return p.lower().endswith(SQLITE_SUFFIXES)


def is_sqlite_repo(drepo) -> bool:
    """True if *drepo* is a dulwich-sqlite repository object."""
    return type(drepo).__module__.startswith("dulwich_sqlite")


def _sqlite_repo_class():
    try:
        from dulwich_sqlite import SqliteRepo
    except ImportError as e:  # pragma: no cover - depends on environment
        raise ImportError(_INSTALL_HINT) from e
    return SqliteRepo


def compress_method(compression: int | None) -> str | bool:
    """Map vost's git-style compression level to a dulwich-sqlite method.

    0 disables compression; any other level (or None, git's default of 6)
    uses zstd.  dulwich-sqlite has no notion of levels.
    """
    return False if compression == 0 else "zstd"


def open_sqlite_repo(path: str | os.PathLike[str]):
    return _sqlite_repo_class()(os.fspath(path))


def init_sqlite_repo(path: str | os.PathLike[str], *, compression: int | None = None):
    return _sqlite_repo_class().init_bare(
        os.fspath(path), compress=compress_method(compression)
    )


def set_compression(drepo, compression: int) -> None:
    """Change compression for objects written from now on."""
    method = compress_method(compression)
    if method:
        drepo.enable_compression(method)
    else:
        drepo.disable_compression()


def save_config(drepo, config) -> None:
    """Persist *config*, whether it lives in a file or in the database."""
    if getattr(config, "path", None):
        config.write_to_path()
    elif hasattr(drepo, "_save_config"):
        drepo._save_config()
    else:  # pragma: no cover
        raise TypeError(f"don't know how to save config for {type(drepo).__name__}")
