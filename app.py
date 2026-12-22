"""PrivateGate - Streamlit arayüzü.

Çalıştırma:
    streamlit run app.py
"""

from __future__ import annotations

import streamlit as st

import db
from llm_client import send_to_llm
from masker import mask_text, unmask_text

st.set_page_config(
    page_title="PrivateGate",
    page_icon="🛡️",
    layout="wide",
)

# DB tablosunu yoksa oluştur.
db.init_db()

# Arayüz etiketleri -> db.CATEGORIES izinli anahtarları
CATEGORY_OPTIONS = {
    "Müşteri Hizmetleri": "musteri_hizmetleri",
    "Sağlık": "saglik",
    "Hukuk": "hukuk",
    "Finans": "finans",
    "İnsan Kaynakları": "insan_kaynaklari",
    "Genel": "genel",
}

TASK_OPTIONS = {
    "Özetle": "summarize",
    "Yanıt Taslağı Yaz": "reply",
}

MODE_OPTIONS = {
    "Demo / Mock (API gerekmez)": "mock",
    "OpenAI API": "openai",
    "Gemini API": "gemini",
}

# Tümü tamamen uydurma/sentetik örnek metinler.
SAMPLES = {
    "Müşteri İade Talebi": (
        "Müşteri Hizmetleri",
        "Merhaba, ben Ayşe Yılmaz. 4521 numaralı siparişimdeki ürün hasarlı geldi.\n"
        "Ödemeyi 4111 1111 1111 1111 numaralı kartla yapmıştım; iadeyi\n"
        "TR00 0001 2345 6789 0123 4567 89 IBAN'ıma gönderebilirsiniz.\n"
        "TCKN: 10000000146, telefon: 0500 123 45 67, e-posta: ayse.yilmaz@example.com\n"
        "Ulaşamazsanız yine +905001234567 numarasına mesaj bırakın. Ayşe Yılmaz",
    ),
    "Hasta Notu (Özel Nitelikli Veri)": (
        "Sağlık",
        "Hasta: Mehmet Demir, TCKN 12345678950, Doğum Tarihi: 12.03.1985.\n"
        "Dr. Zeynep Kaya tarafından görüldü. Boğaz ağrısı şikayeti var, reçete yazıldı.\n"
        "Yakını Elif Hanım'a +90 (500) 765-43-21 numarasından ulaşılabilir.",
    ),
    "Sözleşme / Araç Özeti": (
        "Hukuk",
        "Sayın Ahmet Aydın, 34 ABC 123 plakalı araç kiralama sözleşmesi incelendi.\n"
        "Pasaport no: U12345678. Onay için sozlesme@example.com adresine veya "
        "0532 000 11 22 numarasına dönüş yapılmasını rica ederiz.",
    ),
}

# Oturum durumu
for key, default in (
    ("input_text", SAMPLES["Müşteri İade Talebi"][1]),
    ("selected_category", SAMPLES["Müşteri İade Talebi"][0]),
    ("last_analysis", None),
    ("last_analyzed_text", ""),
    ("last_llm_result", None),
):
    if key not in st.session_state:
        st.session_state[key] = default


def _load_sample(name: str) -> None:
    cat, text = SAMPLES[name]
    st.session_state.selected_category = cat
    st.session_state.input_text = text
    st.session_state.last_analysis = None
    st.session_state.last_llm_result = None


def _risk_badge(level: str) -> None:
    if level == "Yüksek":
        st.error(f"Risk Seviyesi: **{level}**")
    elif level == "Orta":
        st.warning(f"Risk Seviyesi: **{level}**")
    else:
        st.success(f"Risk Seviyesi: **{level}**")


# ---------------------------------------------------------------------------
# Başlık
# ---------------------------------------------------------------------------
st.title("🛡️ PrivateGate")
st.caption("Verin yerelde, yapay zekâ kontrolde. — *Tüm örnekler sentetiktir.*")

tab_demo, tab_audit = st.tabs(["Canlı Demo", "Denetim Paneli (SQL)"])

# ---------------------------------------------------------------------------
# SEKME 1: CANLI DEMO
# ---------------------------------------------------------------------------
with tab_demo:
    st.markdown("**Hazır Sentetik Senaryolar**")
    sample_cols = st.columns(len(SAMPLES))
    for col, sample_name in zip(sample_cols, SAMPLES):
        with col:
            st.button(
                sample_name,
                use_container_width=True,
                on_click=_load_sample,
                args=(sample_name,),
            )

    st.divider()
    left_col, right_col = st.columns(2, gap="large")

    with left_col:
        st.subheader("1. Girdi ve Ayarlar")
        text_input = st.text_area(
            "Orijinal metin (cihazınızdan çıkmaz)",
            key="input_text",
            height=200,
        )

        opt_c1, opt_c2 = st.columns(2)
        with opt_c1:
            cat_label = st.selectbox(
                "Kategori",
                list(CATEGORY_OPTIONS.keys()),
                index=list(CATEGORY_OPTIONS.keys()).index(
                    st.session_state.selected_category
                ),
            )
            st.session_state.selected_category = cat_label
        with opt_c2:
            task_label = st.selectbox("Görev", list(TASK_OPTIONS.keys()))

        mode_label = st.selectbox("LLM Modu", list(MODE_OPTIONS.keys()))
        detect_names = st.checkbox("Kişi adlarını da tespit et", value=True)

        if st.button("Analiz Et ve Maskele", type="primary", use_container_width=True):
            if not text_input.strip():
                st.warning("Lütfen analiz edilecek bir metin girin.")
            else:
                st.session_state.last_analysis = mask_text(
                    text_input, detect_names=detect_names
                )
                st.session_state.last_analyzed_text = text_input
                st.session_state.last_llm_result = None

    with right_col:
        st.subheader("2. Yerel Analiz ve Maskeli Çıktı")
        analysis = st.session_state.last_analysis

        if analysis is None:
            st.info(
                "Soldaki metni kontrol edip **Analiz Et ve Maskele** butonuna tıklayın."
            )
        elif text_input != st.session_state.last_analyzed_text:
            st.warning(
                "Metin değişti. Devam etmeden önce yeniden **Analiz Et ve Maskele** "
                "butonuna basın."
            )
        else:
            _risk_badge(analysis.risk_level)

            m1, m2, m3 = st.columns(3)
            m1.metric("Maskelenen", analysis.total_masked)
            m2.metric("Süre", f"{analysis.elapsed_ms:.2f} ms")
            m3.metric(
                "Tür Sayısı",
                len(analysis.counts),
            )

            st.text_area(
                "Dış LLM'e gidecek güvenli (takma adlandırılmış) metin",
                value=analysis.masked_text,
                height=160,
                disabled=True,
            )

            if analysis.counts:
                summary = ", ".join(f"{k}: {v}" for k, v in analysis.counts.items())
                st.caption(f"Tespit edilen benzersiz değerler: {summary}")

            allow_send = True
            if analysis.has_special_category:
                st.error(
                    "⚠️ **KVKK Özel Nitelikli Veri Uyarısı:** "
                    + ", ".join(analysis.special_category_warnings)
                    + ". Sağlık verisi maskelenmeden özetlenmek üzere işaretlendi; "
                    "gönderim öncesi açık onayınız gerekir."
                )
                allow_send = st.checkbox(
                    "Riski anladım, yine de yapay zekâya gönder",
                    key="confirm_special_category",
                )

            if st.button(
                "Yapay Zekâya Gönder",
                disabled=not allow_send,
                use_container_width=True,
            ):
                try:
                    llm_res = send_to_llm(
                        analysis.masked_text,
                        task=TASK_OPTIONS[task_label],
                        mode=MODE_OPTIONS[mode_label],
                    )
                    restored = unmask_text(llm_res.text, analysis.mapping)

                    # Veri minimizasyonu: yalnızca sayı, tür adı ve kategori kaydedilir.
                    db.log_event(
                        category=CATEGORY_OPTIONS[cat_label],
                        masked_count=analysis.total_masked,
                        risk_level=analysis.risk_level,
                        detected_types=analysis.counts,
                        has_special_category=analysis.has_special_category,
                    )

                    st.session_state.last_llm_result = {
                        "provider": llm_res.provider,
                        "masked_reply": llm_res.text,
                        "restored_reply": restored,
                        "preserved": llm_res.preserved_tokens,
                        "missing": llm_res.missing_tokens,
                    }
                except Exception as exc:
                    st.error(f"LLM çağrısı sırasında hata oluştu: {exc}")

    # Sonuç alanı
    llm_out = st.session_state.last_llm_result
    if llm_out:
        st.divider()
        st.subheader(f"3. Yanıt Karşılaştırması — {llm_out['provider']}")
        if llm_out["missing"]:
            st.warning(
                "Model bazı etiketleri korumamış olabilir: "
                + ", ".join(llm_out["missing"])
            )
        else:
            st.success(
                f"Tüm etiketler başarıyla korundu ({len(llm_out['preserved'])} adet)."
            )

        res_c1, res_c2 = st.columns(2, gap="large")
        with res_c1:
            st.markdown("**LLM'den Gelen Maskeli Cevap**")
            st.info(llm_out["masked_reply"])
        with res_c2:
            st.markdown("**Yerelde Geri Birleştirilmiş Son Cevap**")
            st.success(llm_out["restored_reply"])

# ---------------------------------------------------------------------------
# SEKME 2: DENETİM PANELİ (SQL)
# ---------------------------------------------------------------------------
with tab_audit:
    st.subheader("Denetim ve KVKK Uyum Özeti (SQLite)")
    st.caption(
        "Veri minimizasyonu gereği bu panelde hiçbir ham metin, TCKN, IBAN veya "
        "ad-soyad tutulmaz."
    )

    stats = db.get_summary_stats()
    k1, k2, k3, k4 = st.columns(4)
    k1.metric("Toplam İşlem", stats["total_events"])
    k2.metric("Engellenen Hassas Veri", stats["total_masked"])
    k3.metric("Yüksek Riskli İşlem", stats["by_risk"].get("Yüksek", 0))
    k4.metric("Özel Nitelikli Veri Uyarısı", stats["special_category_events"])

    st.divider()
    chart_col, risk_col = st.columns(2, gap="large")
    with chart_col:
        st.markdown("**Veri Türü Dağılımı (Olay Sayısı)**")
        if stats["by_type"]:
            st.bar_chart(stats["by_type"])
        else:
            st.info("Henüz kayıt yok. Canlı Demo sekmesinden bir işlem çalıştırın.")
    with risk_col:
        st.markdown("**Risk Seviyesi Dağılımı**")
        if stats["total_events"] > 0:
            st.bar_chart(stats["by_risk"])
        else:
            st.info("Henüz kayıt yok.")

    st.divider()
    st.markdown("**Son 20 Denetim Kaydı**")
    recent = db.get_recent_logs(limit=20)
    if recent:
        st.dataframe(recent, use_container_width=True, hide_index=True)
    else:
        st.info("Gösterilecek denetim kaydı bulunmuyor.")