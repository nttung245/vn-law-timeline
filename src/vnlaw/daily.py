"""Một lượt chạy hằng ngày: kéo trí nhớ từ S3 về, chạy sáu bước của `pipeline`, đẩy kết quả lên, rồi
để dbt dựng lại lịch sử các điều khoản.

Ổ đĩa của cụm chỉ là chỗ làm việc tạm. Cụm bị xóa rồi dựng lại vẫn chạy tiếp được, vì những gì cần
nhớ nằm trên S3:

    pipeline/state.json          mỗi văn bản đã xử lý tới bản sửa ngày nào
    pipeline/runs/<ngày>.tar.gz  kết quả từng bước của một ngày, để chạy lại ngày đó ra đúng như cũ
    raw/<mã>/<băm>.html          HTML gốc

`state.json` được ghi sau cùng, nên một lượt đẩy hỏng giữa chừng không làm mất văn bản nào: lượt sau
thấy chúng chưa được ghi nhớ và xử lý lại. dbt chạy sau đó và lần nào cũng dựng lại cả bảng, nên một
lần hỏng được lần sau bù.

Không đặt `VNLAW_BUCKET` thì các bước dùng AWS không làm gì, và mọi thứ chỉ nằm trên ổ đĩa.
"""

import io
import json
import os
import shutil
import subprocess
import tarfile
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from pathlib import Path
from tempfile import TemporaryDirectory

from vnlaw import lake, pipeline
from vnlaw.lake import Lake
from vnlaw.pipeline import Run

STEPS = ("restore", *pipeline.STEPS, "publish", "versions")
_STATE = "pipeline/state.json"


class StateConflict(Exception):
    """Một cụm khác đã ghi trí nhớ mới trong lúc lượt này đang chạy."""


class VersionsFailed(Exception):
    """dbt không dựng được bảng, hoặc bảng dựng ra không qua test."""


def run(step: str, day: date, root: Path) -> dict[str, int]:
    if step in pipeline.STEPS:
        return pipeline.run(step, day, root)
    if "VNLAW_BUCKET" not in os.environ:
        return {"skipped": 1}
    if step == "versions":
        return versions()
    warehouse = lake.connect(
        os.environ["VNLAW_BUCKET"],
        os.environ["VNLAW_DATABASE"],
        os.environ["VNLAW_WORKGROUP"],
        os.environ.get("AWS_REGION", "us-east-1"),
    )
    return {"restore": restore, "publish": publish}[step](root, day, warehouse)


def restore(root: Path, day: date, warehouse: Lake) -> dict[str, int]:
    """Bản trên S3 luôn được tin hơn bản trên ổ đĩa.

    Ổ đĩa có thể mới hơn nếu lượt trước chạy xong mà chưa đẩy được. Bỏ phần đó đi vẫn an toàn: các
    văn bản ấy chưa được ghi nhớ trên S3 nên lượt này tự tìm thấy lại.
    """
    root.mkdir(parents=True, exist_ok=True)
    found = _get(warehouse, _STATE)
    _etag_file(root).unlink(missing_ok=True)
    if found:
        body, etag = found
        pipeline.write_text(root / "state.json", body.decode())
        pipeline.write_text(_etag_file(root), etag)

    run = Run(root, day)
    archive = None if run.folder.exists() else _get(warehouse, _archive(day))
    if archive:
        _unpack(run, archive[0], warehouse)
    state = root / "state.json"
    known = json.loads(state.read_text(encoding="utf-8"))["seen"] if state.exists() else {}
    return {"known_documents": len(known), "day_restored": int(archive is not None)}


def publish(root: Path, day: date, warehouse: Lake, extractor: str | None = None) -> dict[str, int]:
    """Đưa một ngày đã đối soát xong lên S3 và Athena. Chạy lại không đổi gì."""
    result = lake.load(root, day, warehouse, extractor)
    packed = io.BytesIO()
    with tarfile.open(fileobj=packed, mode="w:gz") as tar:
        tar.add(Run(root, day).folder, arcname=".")
    warehouse.s3.put_object(Bucket=warehouse.bucket, Key=_archive(day), Body=packed.getvalue())
    _put_state(root, warehouse)
    return result


def versions() -> dict[str, int]:
    """Dựng lại `provision_versions` từ mọi thay đổi đã nạp, rồi chạy các test dữ liệu.

    Unit test của dbt không chạy ở đây: chúng kiểm SQL chứ không kiểm dữ liệu, và tốn hơn một phút.
    """
    project = os.environ.get("VNLAW_DBT_PROJECT", "dbt")
    with TemporaryDirectory() as out:
        command = [os.environ.get("VNLAW_DBT", "dbt"), "--no-use-colors", "build"]
        command += ["--exclude-resource-type", "unit_test"]
        command += ["--project-dir", project, "--profiles-dir", project]
        command += ["--target-path", out, "--log-path", out]
        done = subprocess.run(command, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        print(done.stdout)
        report = Path(out) / "run_results.json"
        results = json.loads(report.read_text())["results"] if report.exists() else []
    bad = [r["unique_id"] for r in results if r["status"] in ("error", "fail")]
    if done.returncode or bad:
        raise VersionsFailed(", ".join(bad) or done.stdout[-500:])
    count = Counter(r["status"] for r in results)
    return {"built": count["success"], "passed": count["pass"], "warnings": count["warn"]}


def _put_state(root: Path, warehouse: Lake) -> None:
    body = (root / "state.json").read_bytes()
    current = _get(warehouse, _STATE)
    if current and current[0] == body:
        return
    known = _etag_file(root)
    # S3 chỉ nhận nếu bản đang có đúng là bản đã kéo về lúc đầu, hoặc chưa có bản nào.
    condition = {"IfMatch": known.read_text()} if known.exists() else {"IfNoneMatch": "*"}
    try:
        saved = warehouse.s3.put_object(Bucket=warehouse.bucket, Key=_STATE, Body=body, **condition)
    except warehouse.s3.exceptions.ClientError as error:
        if error.response["Error"]["Code"] not in (
            "PreconditionFailed",
            "ConditionalRequestConflict",
        ):
            raise
        raise StateConflict("trí nhớ trên S3 đã đổi, chạy lại từ bước restore") from error
    pipeline.write_text(known, saved["ETag"])


def _unpack(run: Run, archive: bytes, warehouse: Lake) -> None:
    """Giải nén ra chỗ tạm rồi đổi tên, để pod chết giữa chừng không để lại một ngày dở dang."""
    temporary = run.folder.with_name(f".{run.day}.tmp")
    shutil.rmtree(temporary, ignore_errors=True)
    with tarfile.open(fileobj=io.BytesIO(archive)) as tar:
        tar.extractall(temporary, filter="data")
    pages = [json.loads(p.read_text(encoding="utf-8")) for p in temporary.glob("fetch/*.json")]
    missing = {page["raw"] for page in pages if not (run.root / page["raw"]).exists()}

    def download(key: str) -> None:
        found = _get(warehouse, key)
        if found is None:
            raise FileNotFoundError(f"thiếu {key} trên S3")
        pipeline.write_text(run.root / key, found[0].decode())

    with ThreadPoolExecutor(8) as pool:
        list(pool.map(download, sorted(missing)))
    os.replace(temporary, run.folder)


def _get(warehouse: Lake, key: str) -> tuple[bytes, str] | None:
    try:
        response = warehouse.s3.get_object(Bucket=warehouse.bucket, Key=key)
    except warehouse.s3.exceptions.NoSuchKey:
        return None
    with response["Body"] as body:
        return body.read(), response["ETag"]


def _archive(day: date) -> str:
    return f"pipeline/runs/{day}.tar.gz"


def _etag_file(root: Path) -> Path:
    return root / "state.etag"
