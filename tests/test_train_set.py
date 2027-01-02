"""Đề thi lọt vào dữ liệu huấn luyện thì mọi điểm số sau đó đều vô nghĩa."""

import json
import re
from itertools import combinations

import pytest

from vnlaw import cli

PAGE = "https://vbpl.vn/van-ban/chi-tiet/"


def sets():
    return {name: cli._read_list(name) for name in (*cli.SETS, cli.TRAIN)}


def test_no_document_is_in_two_sets():
    for (one, urls), (other, more) in combinations(sets().items(), 2):
        shared = {k for u in urls for k in cli._keys(u)} & {k for u in more for k in cli._keys(u)}
        assert not shared, f"{one} và {other} có chung {shared}"


def test_training_documents_come_from_other_fields_and_repeat_no_other_document():
    for url in cli._read_list(cli.TRAIN):
        assert not re.search(cli.LABOUR, url)
        assert "/van-ban-hop-nhat" not in url


@pytest.fixture
def workspace(tmp_path, monkeypatch):
    monkeypatch.setattr(cli, "EVALS", tmp_path / "evals")
    for name, url in (("dev", "quyet-dinh-a--1"), ("test", "nghi-dinh-b--2")):
        (tmp_path / "evals" / name).mkdir(parents=True)
        (tmp_path / "evals" / name / "sample.txt").write_text(PAGE + url + "\n")
    parsed = tmp_path / "root/runs/2027-01-01/parse"
    parsed.mkdir(parents=True)

    def add(*names):
        for i, name in enumerate(names):
            (parsed / f"{i}.json").write_text(json.dumps({"url": PAGE + name}))
        return ["sample-train", "--root", str(tmp_path / "root")]

    return add


def test_only_documents_that_cannot_leak_are_chosen(workspace, capsys):
    command = workspace(
        "thong-tu-thue--9",
        "quyet-dinh-a--1",
        "nghi-dinh-b--77",  # cùng văn bản với test, nhưng trang đã đổi mã
        "thong-tu-ve-tien-luong--10",
        "van-ban-hop-nhat-so-5--11",
    )
    assert cli.main(command) == 0
    assert cli._read_list(cli.TRAIN) == [PAGE + "thong-tu-thue--9"]
    assert "bỏ 2 nằm trong dev hoặc test" in capsys.readouterr().out


def test_an_existing_training_set_is_not_replaced(workspace):
    command = workspace("thong-tu-thue--9")
    cli.main(command)
    with pytest.raises(SystemExit, match="đã có"):
        cli.main(command)
