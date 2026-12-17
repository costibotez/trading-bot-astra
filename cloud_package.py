"""Build a minimal, credential-free Docker context before a Vercel deploy."""
from pathlib import Path
import shutil

ROOT=Path(__file__).resolve().parent
FILES=('app.py','engine.py','research.py','live.py','compare.py','selective_run.py',
       'trend.py','trend_run.py','equities.py','cloud_model.py','cloud_report.py',
       'cloud_store.py','cloud_worker.py','cloud_trials.py','trials.py','challenger.py','requirements.txt',
       'data/selective-plan.json')

if __name__=='__main__':
    target=ROOT/'worker'
    for path in FILES:
        shutil.copyfile(ROOT/path,target/Path(path).name)
    allowed={Path(path).name for path in FILES}|{'Dockerfile'}
    if set(p.name for p in target.iterdir())!=allowed:
        raise ValueError('Unexpected file in daemon build directory')
