"""Uji simulator Tilik: offline, terpisah, dan menjalankan alur nyata."""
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
