"""GitStore backed by a single SQLite file (dulwich-sqlite)."""

import os

import pytest

pytest.importorskip("dulwich_sqlite")

from vost import GitStore  # noqa: E402
from vost._sqlite import is_sqlite_path, is_sqlite_repo  # noqa: E402

BIG = bytes(range(256)) * 400  # 100 KiB, chunked by dulwich-sqlite


@pytest.fixture
def db(tmp_path):
    return tmp_path / "store.db"


def _write_tree(root):
    (root / "sub").mkdir(parents=True)
    (root / "a.txt").write_bytes(b"alpha\n")
    (root / "sub" / "b.bin").write_bytes(BIG)


class TestDetection:
    @pytest.mark.parametrize("name", ["x.db", "x.sqlite", "x.SQLITE3"])
    def test_suffixes(self, tmp_path, name):
        assert is_sqlite_path(tmp_path / name)

    def test_git_dir_is_not_sqlite(self, tmp_path):
        GitStore.open(tmp_path / "plain.git")
        assert not is_sqlite_path(tmp_path / "plain.git")

    def test_existing_file_detected_by_header(self, tmp_path, db):
        GitStore.open(db)._repo._drepo.close()  # checkpoint WAL before renaming
        renamed = tmp_path / "store"
        os.rename(db, renamed)
        assert is_sqlite_path(renamed)
        assert GitStore.open(renamed, create=False).branches["main"].ls() == []


class TestBasics:
    def test_create_write_reopen(self, db):
        store = GitStore.open(db)
        assert db.is_file()
        assert is_sqlite_repo(store._repo._drepo)
        store.branches["main"].write("dir/hello.txt", b"hello")

        again = GitStore.open(db, create=False)
        assert again.branches["main"].read("dir/hello.txt") == b"hello"
        assert again.branches["main"].ls() == ["dir"]

    def test_branchless_and_custom_branch(self, tmp_path):
        assert len(GitStore.open(tmp_path / "a.db", branch=None).branches) == 0
        assert "dev" in GitStore.open(tmp_path / "b.db", branch="dev").branches

    def test_open_missing_raises(self, db):
        with pytest.raises(FileNotFoundError):
            GitStore.open(db, create=False)

    def test_same_hashes_as_git_directory(self, tmp_path):
        a = GitStore.open(tmp_path / "a.db").branches["main"].write("f", BIG)
        b = GitStore.open(tmp_path / "b.git").branches["main"].write("f", BIG)
        assert a.stat("f").hash == b.stat("f").hash
        assert a.tree_hash == b.tree_hash

    def test_history_tags_batch(self, db):
        store = GitStore.open(db)
        fs = store.branches["main"].write("a", b"1")
        store.tags["v1"] = fs
        with store.branches["main"].batch() as b:
            b.write("b", b"2")
            b.remove("a")
        head = store.branches["main"]
        assert head.ls() == ["b"]
        assert head.back(1).ls() == ["a"]
        assert store.tags["v1"].read("a") == b"1"
        assert not store.tags["v1"].writable

    def test_notes(self, db):
        store = GitStore.open(db)
        fs = store.branches["main"].write("a", b"1")
        store.notes.commits[fs.commit_hash] = "reviewed"
        reopened = GitStore.open(db)
        assert reopened.notes.commits[fs.commit_hash] == "reviewed"


class TestReads:
    def test_ranged_reads(self, db):
        store = GitStore.open(db)
        fs = store.branches["main"].write("big.bin", BIG)
        assert fs.read("big.bin", offset=1000, size=8) == BIG[1000:1008]
        assert fs.read("big.bin", offset=len(BIG) - 4) == BIG[-4:]
        assert fs.read("big.bin", size=3) == BIG[:3]
        h = fs.stat("big.bin").hash
        assert store.read_by_hash(h, offset=70000, size=5) == BIG[70000:70005]
        assert fs.read_by_hash(h, offset=5, size=5) == BIG[5:10]
        assert store.read_by_hash(h) == BIG

    def test_ranged_read_errors(self, db):
        fs = GitStore.open(db).branches["main"].write("d/f", b"x")
        with pytest.raises(IsADirectoryError):
            fs.read("d", offset=0, size=1)
        with pytest.raises(FileNotFoundError):
            fs.read("missing", offset=0, size=1)

    def test_sizes(self, db):
        fs = GitStore.open(db).branches["main"].write("big.bin", BIG)
        assert fs.stat("big.bin").size == len(BIG)
        assert fs.size("big.bin") == len(BIG)


class TestStoreOptions:
    def test_compression_off_and_on(self, tmp_path):
        raw = GitStore.open(tmp_path / "raw.db", compression=0)
        raw.branches["main"].write("f", BIG)
        z = GitStore.open(tmp_path / "z.db")
        z.branches["main"].write("f", BIG)
        assert GitStore.open(tmp_path / "raw.db").branches["main"].read("f") == BIG
        assert GitStore.open(tmp_path / "z.db").branches["main"].read("f") == BIG
        cfg = raw._repo._drepo.get_config()
        assert cfg.get((b"core",), b"compression") == b"0"

    def test_config_persists_in_database(self, db):
        GitStore.open(db, compression=0, big_file_threshold=0)
        cfg = GitStore.open(db)._repo._drepo.get_config()
        assert cfg.get((b"core",), b"bigFileThreshold") == b"0"
        assert cfg.get((b"pack",), b"bigFileThreshold") == b"0"

    def test_pack_and_gc_are_noops(self, db):
        store = GitStore.open(db)
        store.branches["main"].write("f", b"x")
        assert store.pack() == 0
        assert store.gc() == 0
        assert store.branches["main"].read("f") == b"x"


class TestInterop:
    def test_copy_in_and_sync_in(self, db, tmp_path):
        src = tmp_path / "src"
        _write_tree(src)
        store = GitStore.open(db)
        fs = store.branches["main"].copy_in(str(src) + "/", "data")
        assert fs.read("data/sub/b.bin") == BIG
        (src / "a.txt").write_bytes(b"changed\n")
        fs = store.branches["main"].sync_in(str(src), "data")
        assert fs.read("data/a.txt") == b"changed\n"

    def test_bundle_roundtrip_between_backends(self, tmp_path):
        sq = GitStore.open(tmp_path / "s.db")
        fs = sq.branches["main"].write("f", BIG)
        bundle = str(tmp_path / "b.bundle")
        sq.bundle_export(bundle)

        git_store = GitStore.open(tmp_path / "g.git", branch=None)
        git_store.bundle_import(bundle)
        assert git_store.branches["main"].commit_hash == fs.commit_hash

        sq2 = GitStore.open(tmp_path / "s2.db", branch=None)
        sq2.bundle_import(bundle)
        assert sq2.branches["main"].read("f") == BIG

    def test_backup_sqlite_to_git_directory(self, tmp_path):
        sq = GitStore.open(tmp_path / "s.db")
        fs = sq.branches["main"].write("f", b"data")
        target = tmp_path / "mirror.git"
        sq.backup(str(target))
        mirror = GitStore.open(target, create=False)
        assert mirror.branches["main"].commit_hash == fs.commit_hash


class TestCli:
    def test_init_cp_ls_cat_destroy(self, runner, tmp_path):
        from vost.cli import main

        db = str(tmp_path / "cli.db")
        assert runner.invoke(main, ["init", "--repo", db]).exit_code == 0
        f = tmp_path / "f.txt"
        f.write_text("hi\n")
        r = runner.invoke(main, ["cp", "--repo", db, str(f), ":"])
        assert r.exit_code == 0, r.output
        r = runner.invoke(main, ["ls", "--repo", db])
        assert "f.txt" in r.output
        r = runner.invoke(main, ["cat", "--repo", db, ":f.txt"])
        assert r.output == "hi\n"
        r = runner.invoke(main, ["destroy", "--repo", db, "-f"])
        assert r.exit_code == 0, r.output
        assert not any(p.name.startswith("cli.db") for p in tmp_path.iterdir())
