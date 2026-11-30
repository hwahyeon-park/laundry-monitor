"""배포에 필요한 파일만 ZIP에 포함. 비밀 설정/가상환경은 포함하지 않는다."""
from pathlib import Path
from zipfile import ZipFile, ZIP_DEFLATED

root = Path(__file__).resolve().parent
target = root / "laundry-writer-deploy.zip"
with ZipFile(target, "w", ZIP_DEFLATED) as archive:
    for name in ("function_app.py", "summary.py", "requirements.txt", "host.json",
                 "cycle_worker.py", "cycle_detector.py", "cycle_progress.py", "notifications.py", "table_state.py", "realtime.py"):
        archive.write(root / name, name)
print(target)
