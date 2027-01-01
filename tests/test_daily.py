import json
import shutil
import sys

import pytest
from test_lake import warehouse
from test_pipeline import DAY, NEXT, Site, page, published, run_day

from vnlaw import daily


def whole_day(root, site, target, day=DAY):
    target.athena.count = sum(1 for _ in site.pages)  # mỗi trang mẫu gây ra đúng một thay đổi
    daily.restore(root, day, target)
    run_day(root, site, day)
    return daily.publish(root, day, target)


def test_a_new_cluster_continues_where_the_deleted_one_stopped(tmp_path):
    target, site = warehouse(), Site(a=(DAY, page()))
    whole_day(tmp_path / "old", site, target)
    shutil.rmtree(tmp_path / "old")

    site.pages["b"] = (NEXT, page())
    site.pages["a"] = (DAY, page())
    site.requests.clear()
    assert daily.restore(tmp_path / "new", NEXT, target) == {
        "known_documents": 1,
        "day_restored": 0,
    }
    run_day(tmp_path / "new", site, NEXT)
    # `a` được xem lại một lần vì sitemap chỉ ghi ngày; quan trọng là trí nhớ cũ còn nguyên.
    assert json.loads((tmp_path / "new/state.json").read_text())["since"] == "2026-12-30"
    assert sorted(site.requests) == ["a", "b"]


def test_rerunning_a_published_day_on_a_new_cluster_changes_nothing(tmp_path):
    target, site = warehouse(), Site(a=(DAY, page()))
    whole_day(tmp_path / "old", site, target)
    before, stored = published(tmp_path / "old"), dict(target.s3.objects)
    site.requests.clear()
    site.pages["late"] = (DAY, page())  # Xuất hiện sau khi danh sách của ngày đã chốt.

    assert daily.restore(tmp_path / "new", DAY, target)["day_restored"] == 1
    run_day(tmp_path / "new", site, DAY)
    target.athena.count = 1
    daily.publish(tmp_path / "new", DAY, target)
    assert published(tmp_path / "new") == before
    assert site.requests == []
    assert target.s3.objects["pipeline/state.json"] == stored["pipeline/state.json"]


def test_state_is_written_last(tmp_path):
    target = warehouse()
    whole_day(tmp_path, Site(a=(DAY, page())), target)
    assert target.s3.writes[-1] == "pipeline/state.json"


def test_a_failed_publish_is_picked_up_by_the_next_day(tmp_path):
    target, site = warehouse(), Site(a=(DAY, page()))
    whole_day(tmp_path, site, target)
    site.pages = {"b": (DAY, page())}
    daily.restore(tmp_path, NEXT, target)
    run_day(tmp_path, site, NEXT)  # chạy xong nhưng không đẩy được
    site.requests.clear()
    later = NEXT.replace(day=2)
    daily.restore(tmp_path, later, target)
    run_day(tmp_path, site, later)
    assert site.requests == ["b"]


def test_two_clusters_cannot_overwrite_each_other(tmp_path):
    target, site = warehouse(), Site(a=(DAY, page()))
    whole_day(tmp_path / "one", site, target)
    daily.restore(tmp_path / "two", NEXT, target)
    site.pages = {"b": (NEXT, page())}
    whole_day(tmp_path / "one", site, target, NEXT)
    saved = target.s3.objects["pipeline/state.json"]

    site.pages = {"c": (NEXT, page())}
    run_day(tmp_path / "two", site, NEXT)
    with pytest.raises(daily.StateConflict):
        daily.publish(tmp_path / "two", NEXT, target)
    assert target.s3.objects["pipeline/state.json"] == saved


def test_publishing_twice_is_harmless(tmp_path):
    target, site = warehouse(), Site(a=(DAY, page()))
    whole_day(tmp_path, site, target)
    saved = target.s3.objects["pipeline/state.json"]
    daily.publish(tmp_path, DAY, target)
    assert target.s3.objects["pipeline/state.json"] == saved


def test_without_a_bucket_everything_stays_on_disk(tmp_path, monkeypatch):
    monkeypatch.delenv("VNLAW_BUCKET", raising=False)
    assert daily.run("restore", DAY, tmp_path) == {"skipped": 1}
    assert daily.run("publish", DAY, tmp_path) == {"skipped": 1}
    assert daily.run("versions", DAY, tmp_path) == {"skipped": 1}
    assert list(tmp_path.iterdir()) == []


def test_the_dag_restores_first_and_builds_versions_from_what_it_published():
    assert (daily.STEPS[0], *daily.STEPS[-2:]) == ("restore", "publish", "versions")


@pytest.fixture
def dbt(tmp_path, monkeypatch):
    """Một lệnh `dbt` giả, trả về kết quả đặt trước và ghi lại cách nó được gọi."""

    def make(statuses, code=0):
        results = [{"unique_id": f"n{i}", "status": s} for i, s in enumerate(statuses)]
        script = tmp_path / "dbt"
        script.write_text(
            f"#!{sys.executable}\n"
            "import json, pathlib, sys\n"
            f"pathlib.Path({str(tmp_path / 'args')!r}).write_text(' '.join(sys.argv[1:]))\n"
            "out = pathlib.Path(sys.argv[sys.argv.index('--target-path') + 1])\n"
            f"if {bool(statuses)}:\n"
            f"    (out / 'run_results.json').write_text({json.dumps({'results': results})!r})\n"
            "print('lời của dbt')\n"
            f"sys.exit({code})\n"
        )
        script.chmod(0o755)
        monkeypatch.setenv("VNLAW_BUCKET", "kho")
        monkeypatch.setenv("VNLAW_DBT", str(script))
        monkeypatch.setenv("VNLAW_DBT_PROJECT", "/noi/chua/dbt")
        return tmp_path / "args"

    return make


def test_versions_reports_what_dbt_built_and_warned_about(tmp_path, dbt, capfd):
    args = dbt(["success", "success", "pass", "warn"])
    result = daily.run("versions", DAY, tmp_path)
    assert result == {"built": 2, "passed": 1, "warnings": 1}
    assert "--project-dir /noi/chua/dbt" in args.read_text()
    assert "lời của dbt" in capfd.readouterr().out


@pytest.mark.parametrize(
    ("statuses", "message"), [(["success", "fail"], "n1"), ([], "lời của dbt")]
)
def test_a_failed_dbt_test_or_a_crash_fails_the_step(tmp_path, dbt, statuses, message):
    dbt(statuses, code=1)
    with pytest.raises(daily.VersionsFailed, match=message):
        daily.run("versions", DAY, tmp_path)
