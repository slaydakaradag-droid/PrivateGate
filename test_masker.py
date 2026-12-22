"""masker.py testleri. Çalıştırma: python -m pytest -q  (tüm veriler uydurmadır)."""

import pytest

from masker import PROVINCES, mask_text, unmask_text

HEALTH = "Sağlık Verisi (Özel Nitelikli)"


# --- Tutarlılık -------------------------------------------------------------
def test_same_value_gets_same_token():
    result = mask_text("TCKN 10000000146, tekrar 10000000146.")
    assert result.masked_text == "TCKN [TCKN_1], tekrar [TCKN_1]."
    assert result.total_masked == 1
    assert result.counts == {"TCKN": 1}


def test_different_phone_formats_share_token():
    result = mask_text("0500 123 45 67 ve +905001234567")
    assert result.masked_text == "[TELEFON_1] ve [TELEFON_1]"


def test_different_values_get_different_tokens():
    result = mask_text("a@example.com b@example.com")
    assert result.masked_text == "[EPOSTA_1] [EPOSTA_2]"


# --- Geri açma --------------------------------------------------------------
def test_round_trip():
    text = ("Merhaba, ben Ayşe Yılmaz. TCKN 10000000146, kart 4111 1111 1111 1111, "
            "IBAN TR00 0001 2345 6789 0123 4567 89, doğum tarihi 12.03.1985, "
            "plaka 34 ABC 123, pasaport U12345678, e-posta a@example.com, "
            "telefon 0500 123 45 67.")
    result = mask_text(text)
    assert unmask_text(result.masked_text, result.mapping) == text
    for value in result.mapping.values():
        assert value not in result.masked_text


def test_unmask_only_exact_tokens():
    mapping = {"[TCKN_1]": "10000000146"}
    reply = "[tckn_1] [TCKN_ 1] [TCKN_9] [TCKN_1]"
    assert unmask_text(reply, mapping) == "[tckn_1] [TCKN_ 1] [TCKN_9] 10000000146"


def test_mapping_hidden_from_repr():
    assert "10000000146" not in repr(mask_text("10000000146"))


# --- Yanlış pozitifler ------------------------------------------------------
def test_province_list_is_complete():
    assert len(set(PROVINCES)) == 81


@pytest.mark.parametrize("province", PROVINCES)
def test_province_is_not_a_surname(province):
    for text in (f"Dün Ayşe {province} yolundaydı.", f"Sayın {province} Valiliği,"):
        assert "KİŞİ" not in mask_text(text).counts, text


def test_province_surname_with_cue_is_still_masked():
    assert mask_text("Sayın Ahmet Aydın,").masked_text == "Sayın [KİŞİ_1],"


@pytest.mark.parametrize("text", [
    "Sipariş tarihi 12.03.2024.",          # doğum ipucu yok
    "Doğum tarihi 31.02.1990",             # geçersiz tarih
    "Ücret 34 TL 500 olarak görünüyor.",   # birim
    "Telefon 64 GB 128 model.",            # birim
    "Kod 82 ABC 123",                      # il kodu 82 yok
    "Geçersiz TCKN 10000000145",
    "Kart 4111 1111 1111 1112",
])
def test_no_false_positive(text):
    assert mask_text(text).mapping == {}


# --- Yeni etiketler ---------------------------------------------------------
@pytest.mark.parametrize("text, value", [
    ("Doğum Tarihi: 12.03.1985", "12.03.1985"),
    ("D.T. 1985-03-12", "1985-03-12"),
    ("12 Mart 1985 doğumlu", "12 Mart 1985"),
])
def test_birth_date(text, value):
    result = mask_text(text)
    assert result.mapping == {"[DOGUM_TARIHI_1]": value}


@pytest.mark.parametrize("text, value", [
    ("Araç 34 ABC 123 park etti", "34 ABC 123"),
    ("06A12345", "06A12345"),
    ("81 AB 1234", "81 AB 1234"),
    ("plaka: 35 kl 456", "35 kl 456"),
])
def test_plate(text, value):
    assert mask_text(text).mapping == {"[PLAKA_1]": value}


@pytest.mark.parametrize("text, value", [
    ("U12345678 numaralı belge", "U12345678"),
    ("Pasaport no: u1234567", "u1234567"),
])
def test_passport(text, value):
    result = mask_text(text)
    assert result.mapping == {"[PASAPORT_1]": value}
    assert result.risk_level == "Yüksek"


# --- Özel nitelikli veri ----------------------------------------------------
@pytest.mark.parametrize("text", [
    "Boğaz ağrısı var.", "REÇETE yazıldı.", "Tanı: farenjit",
    "Epikriz ektedir.", "Kan tahlili istendi.",
])
def test_health_warning_without_masking(text):
    result = mask_text(text)
    assert result.has_special_category is True
    assert result.special_category_warnings == [HEALTH]
    assert result.masked_text == text
    assert result.risk_level == "Yüksek"


@pytest.mark.parametrize("text", [
    "Bir tanıdık aradı.", "Ürün tanıtımı yapıldı.", "Kargom gecikti.",
])
def test_no_health_warning(text):
    result = mask_text(text)
    assert result.has_special_category is False
    assert result.special_category_warnings == []