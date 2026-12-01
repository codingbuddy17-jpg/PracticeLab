"""
init_db() runs on every boot. Its DPO clean-up must clear only specialties
that cannot carry DPO — it once matched enum VALUES against a column holding
enum NAMES and switched DPO off on every IP-DRG batch at every deploy.
"""
from sqlalchemy import create_engine, text


def test_a_boot_keeps_dpo_on_every_dpo_specialty(tmp_path, monkeypatch):
    import database
    from models import Specialty
    from routers.practicelab_pkg.shared import DPO_SPECIALTIES
    engine = create_engine(f"sqlite:///{tmp_path}/boot.db")
    monkeypatch.setattr(database, "engine", engine)
    database.init_db()
    from sqlalchemy.orm import sessionmaker
    from models import Batch
    db = sessionmaker(bind=engine)()
    for sp in Specialty:
        db.add(Batch(name=f"b-{sp.name}", specialty=sp, charts_per_coder=1,
                     created_by="t", use_weighted=True, use_dpo=True))
    db.commit()
    db.close()
    database.init_db()                                   # the next deploy
    with engine.begin() as c:
        got = dict(c.execute(text("SELECT specialty, use_dpo FROM batches")).fetchall())
    for sp in Specialty:
        assert bool(got[sp.name]) == (sp in DPO_SPECIALTIES), sp
