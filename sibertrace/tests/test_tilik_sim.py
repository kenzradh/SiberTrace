"""Uji simulator Tilik: offline, terpisah, dan menjalankan alur nyata."""
import pytest

from sibertrace.config import Settings
from sibertrace.tilik_sim import run


def test_simulator_offline_menjalankan_alur_tilik():
    hasil = run(n=30, seed=11)
    assert hasil["simulasi"] is True
    assert hasil["profil"] == "simulasi"
    assert hasil["kandidat_diterima"] == 30
    assert hasil["ditolak_saring"] > 0
    assert hasil["verdict_internal"].get("unik", 0) > 0
    assert hasil["verdict_internal"].get("kemiripan_konten", 0) > 0
    assert hasil["terkirim_manual"] > 0
    assert hasil["kirim_ganda_ditolak"] > 0
    assert hasil["hasil_resmi_diimpor"] > 0
    assert hasil["ringkasan"]["total_kandidat"] == 30
    assert hasil["ringkasan"]["belum_diketahui_resmi"] > 0
    assert hasil["ringkasan"]["poin_resmi"] is None
    assert "poin resmi tidak diprediksi" in hasil["catatan"].lower()


def test_simulator_menolak_workdir_berisi_db(tmp_path):
    kerja = tmp_path / "kerja"
    data = kerja / "data"
    data.mkdir(parents=True)
    db_path = Settings(_env_file=None, data_dir=str(data),
                       profile="simulasi").db_path
    db_path.write_bytes(b"jangan-diubah")
    with pytest.raises(FileExistsError):
        run(n=20, seed=3, workdir=str(kerja))
    assert db_path.read_bytes() == b"jangan-diubah"
