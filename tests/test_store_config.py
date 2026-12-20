"""Tests for GitStore.open() compression / big_file_threshold options.

Regression coverage for dulwich >= 1.2.9, which treats core.bigFileThreshold
as a cap on how large a loose object it will inflate.  vost writes small
values (0 for pre-compressed data such as Zarr chunks), which must not make
the repository unreadable.
"""

from dulwich.config import ConfigFile

from vost import GitStore

DATA = b"zarr-chunk-" * 500  # 5.5 KB, well above a 0/1-byte threshold


def _config(path):
    return ConfigFile.from_path(str(path / "config"))


class TestBigFileThreshold:
    def test_zero_threshold_reopen_and_read(self, tmp_path):
        path = tmp_path / "z.git"
        store = GitStore.open(path, compression=0, big_file_threshold=0)
        store.branches["main"].write("chunk", DATA)

        reopened = GitStore.open(path)
        assert reopened.branches["main"].read("chunk") == DATA

    def test_small_threshold_set_by_other_tools(self, tmp_path):
        """A repo whose config another port (or git) set to a tiny value."""
        path = tmp_path / "other.git"
        GitStore.open(path).branches["main"].write("chunk", DATA)
        cfg = _config(path)
        cfg.set((b"core",), b"bigFileThreshold", b"1")
        cfg.write_to_path()

        assert GitStore.open(path).branches["main"].read("chunk") == DATA

    def test_threshold_written_for_git_and_dulwich(self, tmp_path):
        path = tmp_path / "cfg.git"
        GitStore.open(path, compression=0, big_file_threshold=0)
        cfg = _config(path)
        assert cfg.get((b"core",), b"compression") == b"0"
        assert cfg.get((b"core",), b"bigFileThreshold") == b"0"
        assert cfg.get((b"pack",), b"bigFileThreshold") == b"0"

    def test_read_after_pack(self, tmp_path):
        path = tmp_path / "p.git"
        store = GitStore.open(path, compression=0, big_file_threshold=0)
        fs = store.branches["main"].write("a", DATA)
        fs.write("b", DATA + b"!")
        store.pack()

        reopened = GitStore.open(path)
        snap = reopened.branches["main"]
        assert snap.read("a") == DATA
        assert snap.read("b") == DATA + b"!"

    def test_default_threshold_untouched(self, tmp_path):
        """Without the option, vost leaves git's defaults alone."""
        path = tmp_path / "d.git"
        GitStore.open(path)
        cfg = _config(path)
        for section in ((b"core",), (b"pack",)):
            try:
                cfg.get(section, b"bigFileThreshold")
            except KeyError:
                continue
            raise AssertionError(f"unexpected bigFileThreshold in {section}")
