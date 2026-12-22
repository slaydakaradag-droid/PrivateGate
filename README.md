# PrivateGate

**Verin yerelde, yapay zekâ kontrolde.**

PrivateGate, büyük dil modellerine (LLM) metin göndermeden önce kişisel ve hassas verileri cihaz içinde tespit edip geri döndürülebilir takma kodlarla (`[KİŞİ_1]`, `[IBAN_1]`, `[TCKN_1]` vb.) maskeleyen, modelden dönen yanıtı yine yerelde orijinal değerlerle birleştiren KVKK odaklı bir ara katmandır.

> **Not:** Depodaki tüm örnek senaryolar, test verileri ve ekran görüntüsü metinleri tamamen sentetiktir.

## Öne Çıkan Özellikler

* **Yerel Maskeleme ve Geri Açma (`masker.py`):** Yalnızca Python standart kütüphanesini kullanır (Python 3.9+). E-posta, IBAN, kredi kartı (Luhn doğrulamalı), TCKN (resmi algoritma doğrulamalı), telefon, doğum tarihi, pasaport, plaka ve kural tabanlı kişi adlarını tespit eder.
* **Tutarlı Takma Adlandırma:** Aynı değer (ör. `0500 123 45 67` ve `+905001234567`) aynı takma kodu alır. Eşleşme sözlüğü (`mapping`) cihaz dışına çıkmaz ve `repr=False` ile log sızıntısına karşı korunur.
* **Özel Nitelikli Veri (Sağlık) Uyarısı:** Sağlık ifadeleri (ör. *boğaz ağrısı*, *reçete*, *tanı*, *epikriz*, *kan tahlili*) maskelenmeden bırakılır; yüksek risk uyarısı üretilir ve gönderim öncesinde kullanıcıdan açık onay istenir.
* **Veri Minimizasyonu Odaklı Denetim Kaydı (`db.py`):** SQLite tablosu ham metin, maskeli metin veya gerçek değer kabul etmez; yalnızca zaman damgası, kategori, maskelenen adet, risk seviyesi, tespit edilen tür adları ve özel nitelikli veri bayrağını kaydeder.
* **LLM İstemci Katmanı (`llm_client.py`):** Dış modele yalnızca maskelenmiş metni iletir; Demo (Mock), OpenAI ve Gemini modlarını destekler. Yanıtta takma kodların bozulmadan korunup korunmadığını kontrol eder.
* **Web Arayüzü (`app.py`):** Streamlit tabanlı *Canlı Demo* ve *Denetim Paneli (SQL)* sekmeleri ile uçtan uca akışı ve istatistikleri sunar.

## Ekran Görüntüleri

![PrivateGate Arayüzü - Girdi ve Yerel Analiz](demo1.png)
![Girdi Ayarları ve Maskelenmiş Çıktı](demo2.png)
![LLM Maskeli Yanıt ve Yerelde Geri Birleştirilmiş Son Cevap](demo3.png)
![Denetim ve KVKK Uyum Özeti (SQLite)](demosql.png)

## Kurulum ve Test

```bash
pip install -r requirements.txt
pytest
streamlit run app.py
```

## Proje Yapısı

```text
PrivateGate/
├── masker.py          # Yerel tespit, maskeleme ve geri açma motoru
├── db.py              # Veri minimizasyonu ilkeli SQLite denetim kaydı
├── llm_client.py      # Mock / OpenAI / Gemini LLM sarmalayıcısı
├── app.py             # Streamlit web arayüzü
├── test_masker.py     # Pytest doğrulama paketi (113 test)
├── requirements.txt   # Bağımlılık listesi
├── .env.example       # API anahtarı şablonu
├── .gitignore         # Gizli ve yerel dosya dışlamaları
├── demo1.png          # Girdi ve yerel analiz ekran görüntüsü
├── demo2.png          # Girdi ayarları ve maskelenmiş çıktı
├── demo3.png          # Maskeli ve geri birleştirilmiş yanıt karşılaştırması
├── demosql.png        # Denetim ve KVKK uyum özeti (SQLite)
└── README.md
```
