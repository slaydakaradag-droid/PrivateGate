"""PrivateGate - yerel maskeleme katmanı.

Metindeki hassas verileri LLM'e gönderilmeden ÖNCE geri döndürülebilir takma
kodlarla değiştirir; cevap geldiğinde kodları yine yerelde gerçek değerlere
çevirir. Yalnızca Python standart kütüphanesini kullanır (Python 3.9+).

Kullanım:
    sonuc = mask_text(metin)
    cevap = llm_cagir(sonuc.masked_text)        # yalnızca maskeli metin gider
    nihai = unmask_text(cevap, sonuc.mapping)   # mapping cihazdan ÇIKMAZ

Sınırlar: Kural tabanlı tespit eksiksiz değildir. Adres maskelenmez. Sağlık
bilgisi de MASKELENMEZ; yalnızca uyarı üretilir (has_special_category).
"""

from __future__ import annotations

import re
import time
from dataclasses import asdict, dataclass, field
from datetime import date
from typing import Callable, Dict, List, Optional

__all__ = ["MaskResult", "mask_text", "unmask_text", "PROVINCES"]


# ---------------------------------------------------------------------------
# Sonuç yapısı
# ---------------------------------------------------------------------------
@dataclass
class MaskResult:
    masked_text: str
    # repr=False: sonuç nesnesi yanlışlıkla loglanırsa gerçek değerler sızmasın.
    mapping: Dict[str, str] = field(repr=False)
    counts: Dict[str, int]          # tür -> benzersiz değer sayısı
    total_masked: int               # benzersiz hassas değer sayısı
    risk_level: str                 # "Düşük" | "Orta" | "Yüksek"
    elapsed_ms: float
    has_special_category: bool = False
    special_category_warnings: List[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        """Sözlük biçimi (DİKKAT: mapping gerçek değerleri içerir)."""
        return asdict(self)


# ---------------------------------------------------------------------------
# Doğrulayıcılar
# ---------------------------------------------------------------------------
def _digits(value: str) -> str:
    return re.sub(r"\D", "", value)


def is_valid_tckn(value: str) -> bool:
    """TCKN resmi algoritması: 11 hane, ilk hane 0 değil, 10. ve 11. hane kontrolü."""
    if not re.fullmatch(r"[1-9][0-9]{10}", value):
        return False
    d = [int(c) for c in value]
    tenth = (sum(d[0:9:2]) * 7 - sum(d[1:8:2])) % 10
    eleventh = sum(d[:10]) % 10
    return d[9] == tenth and d[10] == eleventh


def is_valid_luhn(value: str) -> bool:
    """16 haneli kart numarası için Luhn kontrolü."""
    number = _digits(value)
    if len(number) != 16 or len(set(number)) == 1:  # 0000... gibi dizileri ele
        return False
    total = 0
    for index, char in enumerate(reversed(number)):
        digit = int(char)
        if index % 2 == 1:
            digit *= 2
            if digit > 9:
                digit -= 9
        total += digit
    return total % 10 == 0


_MONTHS = ("ocak", "şubat", "mart", "nisan", "mayıs", "haziran", "temmuz",
           "ağustos", "eylül", "ekim", "kasım", "aralık")


def _parse_date(value: str) -> Optional[date]:
    """'12.03.1985', '1985-03-12' veya '12 Mart 1985' -> date (geçersizse None)."""
    parts = [p for p in re.split(r"[\s./\-]+", value.strip()) if p]
    if len(parts) != 3:
        return None
    try:
        if len(parts[0]) == 4:                       # yıl-ay-gün
            year, month, day = (int(p) for p in parts)
        else:                                        # gün-ay-yıl
            day, year = int(parts[0]), int(parts[2])
            name = _tr_lower(parts[1])
            month = _MONTHS.index(name) + 1 if name in _MONTHS else int(parts[1])
        return date(year, month, day)
    except ValueError:
        return None


def is_valid_birth_date(value: str) -> bool:
    parsed = _parse_date(value)
    return parsed is not None and date(1900, 1, 1) <= parsed <= date.today()


def _date_key(value: str) -> str:
    return _parse_date(value).isoformat()


# ---------------------------------------------------------------------------
# Yapısal veri desenleri
# ---------------------------------------------------------------------------
_SEP = r"[ \t\u00a0.\-]?"  # telefon ayırıcısı (satır sonunu bilerek içermez)

_EMAIL_RE = re.compile(
    r"(?<![\w.%+\-])[\w.%+\-]+@[\w\-]+(?:\.[\w\-]+)*\.[^\W\d_]{2,}"
)

# IBAN'da mod-97 kontrolü bilerek yapılmaz: hatalı yazılmış bir IBAN da
# kişisel veridir; gizlilik tarafında fazla maskelemek daha güvenlidir.
_IBAN_RE = re.compile(
    r"(?<![A-Za-z0-9])TR(?:[ \t\u00a0\-]?[0-9]){24}(?![0-9])", re.IGNORECASE
)

_CARD_RE = re.compile(r"(?<![0-9])(?:[0-9]{4}[ \-]?){3}[0-9]{4}(?![0-9])")

_TCKN_RE = re.compile(r"(?<![0-9])[1-9][0-9]{10}(?![0-9])")

_PHONE_RE = re.compile(
    rf"""
    (?<![0-9+])
    (?:
        # Ülke kodu veya baştaki 0 varsa: cep (5xx) ve sabit hat (2xx-4xx)
        (?:(?:\+|00)?90{_SEP}(?:0{_SEP})?|0{_SEP})
        (?:\([2-5][0-9]{{2}}\)|[2-5][0-9]{{2}})
      |
        # Öneksiz yazımda yalnızca cep numarası
        (?:\(5[0-9]{{2}}\)|5[0-9]{{2}})
    )
    {_SEP}[0-9]{{3}}{_SEP}[0-9]{{2}}{_SEP}[0-9]{{2}}
    (?![0-9])
    """,
    re.VERBOSE,
)


# Aşağıdaki desenlerde yalnızca (?P<v...>) grubu maskelenir; ipucu metni kalır.

# Her tarih doğum tarihi değildir (sipariş, randevu...). Bu yüzden yalnızca
# doğum ipucu taşıyan tarihler yakalanır.
_MONTH_ALT = (r"(?:[Oo]cak|OCAK|[Şş]ubat|ŞUBAT|[Mm]art|MART|[Nn]isan|NİSAN|"
              r"[Mm]ayıs|MAYIS|[Hh]aziran|HAZİRAN|[Tt]emmuz|TEMMUZ|"
              r"[Aa]ğustos|AĞUSTOS|[Ee]ylül|EYLÜL|[Ee]kim|EKİM|"
              r"[Kk]asım|KASIM|[Aa]ralık|ARALIK)")
_DATE = (r"(?:[0-9]{1,2}[./\-][0-9]{1,2}[./\-][0-9]{4}"
         r"|[0-9]{4}-[0-9]{2}-[0-9]{2}"
         rf"|[0-9]{{1,2}}[ \t]+{_MONTH_ALT}[ \t]+[0-9]{{4}})(?![0-9])")
_BIRTH_RE = re.compile(
    r"(?:(?<![^\W\d_])(?:[Dd]oğum(?:[ \t]+[Tt]arih(?:i(?:m|niz)?)?)?|DOĞUM(?:[ \t]+TARİHİ)?"
    r"|D\.[ \t]?[Tt](?:arihi|\.))[ \t]*[:=]?[ \t]*"
    rf"(?P<v1>{_DATE})"
    rf"|(?<![0-9])(?P<v2>{_DATE})(?=[ \t]+(?:doğumlu|tarihinde[ \t]+do[ğg])))"
)

# Plaka: il kodu 01-81 + (1 harf, 4-5 rakam | 2 harf, 3-4 | 3 harf, 2-3).
# Türk plakalarında Q, W, X ve Türkçe'ye özgü harfler kullanılmaz.
_PL = "[A-PR-VYZ]"
_PLATE_BODY = (
    r"(?:0[1-9]|[1-7][0-9]|8[01])[ \-]?"
    rf"(?:{_PL}[ \-]?[0-9]{{4,5}}|{_PL}{{2}}[ \-]?[0-9]{{3,4}}|{_PL}{{3}}[ \-]?[0-9]{{2,3}})"
    r"(?![0-9A-Za-z])"
)
_PLATE_RE = re.compile(
    # "plaka" ipucu varsa küçük harf de kabul edilir
    r"(?:(?i:plaka(?:m|lı|sı|niz|nız)?(?:[ \t]+(?:no|numarası))?)[ \t]*[:=]?[ \t]*"
    rf"(?P<v1>(?i:{_PLATE_BODY}))"
    rf"|(?<![0-9A-Za-z])(?P<v2>{_PLATE_BODY}))"
)
# İpucu olmadan "34 TL 500" veya "64 GB 128" gibi ifadeler plaka sayılmaz.
_UNIT_LIKE = frozenset({"TL", "TRY", "USD", "EUR", "GB", "MB", "TB", "KG", "KM", "CM", "MM"})


def _plate_key(value: str) -> str:
    return re.sub(r"[ \-]", "", value).upper()


# Pasaport: ipucu yoksa 1 büyük harf + 8 rakam; "pasaport" ipucu varsa
# 6-8 rakam ve küçük harf de kabul edilir.
_PASSPORT_RE = re.compile(
    r"(?:(?i:pasaport(?:um)?(?:[ \t]+(?:no|numarası|numaram))?)[ \t]*[:=]?[ \t]*"
    r"(?P<v1>[A-Za-z][ \-]?[0-9]{6,8})(?![0-9A-Za-z])"
    r"|(?<![0-9A-Za-z])(?P<v2>[A-Z][0-9]{8})(?![0-9A-Za-z]))"
)

# ---------------------------------------------------------------------------
# Özel nitelikli veri (sağlık) uyarısı - maskeleme YAPMAZ
# ---------------------------------------------------------------------------
HEALTH_WARNING = "Sağlık Verisi (Özel Nitelikli)"

# Metin küçük harfe çevrildikten sonra aranır. "tanı" için ekler tek tek
# sayılır; aksi halde "tanıdık", "tanıtım", "tanıştım" da eşleşirdi.
_HEALTH_RE = re.compile(
    r"(?<!\w)(?:"
    r"(?:boğaz|baş|karın|göğüs|bel)[ \t]+ağrı\w*"
    r"|kan[ \t]+(?:tahlil|test)\w*|tahlil[ \t]+sonu[cç]\w*"
    r"|reçete\w*|epikriz\w*|teşhis\w*|ameliyat\w*|muayene\w*|tedavi\w*"
    r"|ila[cç](?:ı|ım|ımı|ını|lar\w*)?|hastalı[kğ]\w*|hastane\w*|hasta[ \t]+notu"
    r"|diyabet\w*|tansiyon\w*|kanser\w*|alerji\w*|psikiyatr\w*|hamile\w*"
    r"|tanı(?:sı(?:nı|na|nda|yla)?|lar[ıi]\w*|yla|ya|yı)?"
    r")(?!\w)"
)


def _special_category_warnings(text: str) -> List[str]:
    # Uyarıya eşleşen kelime bilerek konmaz (veri minimizasyonu).
    return [HEALTH_WARNING] if _HEALTH_RE.search(_tr_lower(text)) else []


# ---------------------------------------------------------------------------
# Kural tabanlı ad-soyad yakalayıcı
# ---------------------------------------------------------------------------
def _tr_lower(value: str) -> str:
    """Türkçe'ye uygun küçük harfe çevirme (I -> ı, İ -> i)."""
    return value.replace("I", "ı").replace("İ", "i").lower()


# İhtiyaca göre genişletin. Listede olmayan adlar ancak unvan/ipucu ile yakalanır.
_FIRST_NAMES = frozenset("""
ahmet mehmet mustafa ali hüseyin hasan ibrahim ismail osman yusuf ömer ramazan
murat emre burak can cem kerem efe arda berk deniz eren furkan gökhan hakan
kemal onur serkan selim sinan tolga uğur volkan yasin yiğit halil süleyman
fatma ayşe emine hatice zeynep elif meryem şerife sultan hanife merve büşra
esra özlem yasemin derya dilek gül gülşen sevgi sibel pınar ebru aslı ceren
ece ezgi gizem seda selin irem nur melek leyla defne duru ada nisa
""".split())

PROVINCES = tuple("""
Adana Adıyaman Afyonkarahisar Ağrı Amasya Ankara Antalya Artvin Aydın Balıkesir
Bilecik Bingöl Bitlis Bolu Burdur Bursa Çanakkale Çankırı Çorum Denizli
Diyarbakır Edirne Elazığ Erzincan Erzurum Eskişehir Gaziantep Giresun Gümüşhane
Hakkari Hatay Isparta Mersin İstanbul İzmir Kars Kastamonu Kayseri Kırklareli
Kırşehir Kocaeli Konya Kütahya Malatya Manisa Kahramanmaraş Mardin Muğla Muş
Nevşehir Niğde Ordu Rize Sakarya Samsun Siirt Sinop Sivas Tekirdağ Tokat
Trabzon Tunceli Şanlıurfa Uşak Van Yozgat Zonguldak Aksaray Bayburt Karaman
Kırıkkale Batman Şırnak Bartın Ardahan Iğdır Yalova Karabük Kilis Osmaniye Düzce
""".split())
# DİKKAT: Aydın gibi bazı il adları gerçek soyadıdır. Dışlama yalnızca ipucusuz
# "ad + soyad" kuralında ve ipucundan sonraki İLK kelimede uygulanır.
_PROVINCE_KEYS = frozenset(_tr_lower(p) for p in PROVINCES)

# Büyük harfle başlasa da ada/soyada dahil edilmeyecek yaygın kelimeler.
_NOT_NAMES = frozenset("""
merhaba selam sayın saygılar saygılarımla sevgiler teşekkür teşekkürler iyi
günler akşamlar sabahlar bu şu o bir ben biz siz dün bugün yarın ancak ama
fakat ayrıca lütfen rica ediyorum hasta doktor hemşire müşteri yetkili ilgili
yakını eşi annesi babası kardeşi komşu komşumuz müdür ekibi hizmetleri destek iade sipariş ürün kargo fatura not tarih telefon eposta
adres iban kart tckn kimlik ad soyad adım soyadım bey hanım bay bayan dr prof
doç uzm av ocak şubat mart nisan mayıs haziran temmuz ağustos eylül ekim kasım
aralık pazartesi salı çarşamba perşembe cuma cumartesi pazar doğum pasaport
plaka reçete tanı epikriz
""".split())

# Büyük harfle başlayan (veya tamamı büyük) tek bir kelime.
_WORD = r"[A-ZÇĞİÖŞÜ](?:[a-zçğıöşüâîû]+|[A-ZÇĞİÖŞÜ]+)(?![^\W\d_])"
_WORD_RE = re.compile(rf"(?<![^\W\d_]){_WORD}")
# Aynı satırda yan yana duran büyük harfli kelime grubu.
_CAPS_RUN_RE = re.compile(rf"(?<![^\W\d_]){_WORD}(?:[ \t]+{_WORD})*")

# Kendisinden SONRA ad beklenen ipuçları.
_BEFORE_CUE_RE = re.compile(
    r"(?:\b(?:[Ss]ayın|SAYIN|Bay|Bayan|Dr\.|Prof\.|Doç\.|Uzm\.|Av\.)"
    r"|\b(?:[Hh]asta(?: [Aa]dı)?|[Mm]üşteri(?: [Aa]dı)?|[Aa]d[ıi]? ?[Ss]oyad[ıi]?)[ \t]*:"
    r"|\b(?:[Bb]enim )?[Aa]dım(?: [Ss]oyadım)?[ \t]*:?)[ \t]*"
)
# Kendisinden ÖNCE ad beklenen unvanlar.
_AFTER_CUE_RE = re.compile(r"[ \t]+(?:Bey|Hanım|BEY|HANIM)(?![a-zçğıöşü])")


def _find_names(text: str) -> List[tuple]:
    """Olası kişi adlarının (başlangıç, bitiş) aralıklarını döndürür."""
    spans: List[tuple] = []

    for run in _CAPS_RUN_RE.finditer(text):
        words = list(_WORD_RE.finditer(text, run.start(), run.end()))
        lowered = [_tr_lower(w.group()) for w in words]
        allowed = [w not in _NOT_NAMES for w in lowered]
        surname_ok = [a and w not in _PROVINCE_KEYS for a, w in zip(allowed, lowered)]

        # Kural 1: bilinen ad + soyad (iki adlı kişiler için ad + ad + soyad).
        i = 0
        while i < len(words) - 1:
            if lowered[i] in _FIRST_NAMES and surname_ok[i + 1]:
                last = i + 1
                if (lowered[last] in _FIRST_NAMES
                        and last + 1 < len(words) and surname_ok[last + 1]):
                    last += 1
                spans.append((words[i].start(), words[last].end()))
                i = last + 1
            else:
                i += 1

        # Kural 2: "... Bey / Hanım" -> öndeki en fazla 3 kelime.
        if _AFTER_CUE_RE.match(text, run.end()) or lowered[-1] in ("bey", "hanım"):
            end = len(words) - (1 if lowered[-1] in ("bey", "hanım") else 0)
            start = end
            while start > 0 and end - start < 3 and allowed[start - 1]:
                start -= 1
            # "Komşumuz Elif Hanım": bilinen bir ad varsa oradan başlat.
            start = next((k for k in range(start, end) if lowered[k] in _FIRST_NAMES), start)
            if start < end:
                spans.append((words[start].start(), words[end - 1].end()))

    # Kural 3: "Sayın X", "Hasta: X", "Adım X" -> sonraki en fazla 3 kelime.
    for cue in _BEFORE_CUE_RE.finditer(text):
        run = _CAPS_RUN_RE.match(text, cue.end())
        if not run:
            continue
        taken = []
        for word in _WORD_RE.finditer(text, run.start(), run.end()):
            lowered_word = _tr_lower(word.group())
            if (lowered_word in _NOT_NAMES or len(taken) == 3
                    or (not taken and lowered_word in _PROVINCE_KEYS)):
                break
            taken.append(word)
        if taken:
            spans.append((taken[0].start(), taken[-1].end()))

    # Birden fazla kural örtüşürse en erken başlayan ve en uzun olan kazanır.
    return sorted(spans, key=lambda s: (s[0], -(s[1] - s[0])))


# ---------------------------------------------------------------------------
# Maskeleme
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class _Detector:
    label: str
    pattern: re.Pattern
    normalize: Callable[[str], str]     # aynı değeri tanımak için kanonik biçim
    validate: Optional[Callable[[str], bool]] = None


# SIRA ÖNEMLİ: önce eşleşen aralığı sahiplenir. Örn. e-posta içindeki rakamlar
# telefon, IBAN içindeki rakamlar kart olarak ikinci kez yakalanmaz.
_DETECTORS = (
    _Detector("EPOSTA", _EMAIL_RE, str.casefold),
    _Detector("IBAN", _IBAN_RE, lambda v: re.sub(r"[\s\-]", "", v).upper()),
    _Detector("KART", _CARD_RE, _digits, is_valid_luhn),
    _Detector("TCKN", _TCKN_RE, str, is_valid_tckn),
    _Detector("TELEFON", _PHONE_RE, lambda v: _digits(v)[-10:]),
    _Detector("DOGUM_TARIHI", _BIRTH_RE, _date_key, is_valid_birth_date),
    _Detector("PASAPORT", _PASSPORT_RE, _plate_key),
    _Detector("PLAKA", _PLATE_RE, _plate_key),
)


@dataclass(frozen=True)
class _Span:
    start: int
    end: int
    label: str
    key: str


def _overlaps(start: int, end: int, spans: List[_Span]) -> bool:
    return any(start < s.end and s.start < end for s in spans)


def _collect_spans(text: str, detect_names: bool) -> List[_Span]:
    spans: List[_Span] = []

    for det in _DETECTORS:
        position = 0
        while True:
            match = det.pattern.search(text, position)
            if not match:
                break
            # İpuculu desenlerde yalnızca v1/v2 grubu değerdir.
            group = next((g for g in ("v1", "v2") if match.groupdict().get(g)), 0)
            value = match.group(group)
            start, end = match.span(group)
            unit_like = (
                det.label == "PLAKA" and group == "v2"
                and re.sub(r"[^A-Z]", "", value) in _UNIT_LIKE
            )
            rejected = (
                unit_like
                or (det.validate is not None and not det.validate(value))
                or _overlaps(start, end, spans)
            )
            if rejected:
                # Bir karakter ilerle: reddedilen adayın içinden başlayan
                # geçerli bir değer kaçmasın.
                position = match.start() + 1
                continue
            spans.append(_Span(start, end, det.label, det.normalize(value)))
            position = match.end()

    if detect_names:
        for start, end in _find_names(text):
            if not _overlaps(start, end, spans):
                key = _tr_lower(" ".join(text[start:end].split()))
                spans.append(_Span(start, end, "KİŞİ", key))

    return sorted(spans, key=lambda s: s.start)


def _risk_level(counts: Dict[str, int], special: bool = False) -> str:
    """Yüksek: kimlik/finans verisi, özel nitelikli veri veya 5+ değer.
    Orta: iletişim, doğum tarihi, plaka verisi veya 3+ değer. Düşük: diğer (hiç bulgu yok dahil).
    "Düşük", metnin güvenli olduğunu garanti ETMEZ.
    """
    total = sum(counts.values())
    if (special or total >= 5
            or any(counts.get(k) for k in ("TCKN", "IBAN", "KART", "PASAPORT"))):
        return "Yüksek"
    if (total >= 3
            or any(counts.get(k) for k in ("TELEFON", "EPOSTA", "DOGUM_TARIHI", "PLAKA"))):
        return "Orta"
    return "Düşük"


def mask_text(text: str, detect_names: bool = True) -> MaskResult:
    """Hassas verileri [TÜR_N] kodlarıyla maskeler.

    Aynı değer (farklı boşluk/tire biçimiyle yazılsa da) aynı kodu alır.
    mapping, değerin metindeki İLK yazılış biçimini saklar.
    """
    started = time.perf_counter()

    mapping: Dict[str, str] = {}
    tokens: Dict[tuple, str] = {}       # (tür, kanonik değer) -> kod
    counters: Dict[str, int] = {}       # tür -> son kullanılan numara
    counts: Dict[str, int] = {}
    parts: List[str] = []
    cursor = 0

    for span in _collect_spans(text, detect_names):
        identity = (span.label, span.key)
        token = tokens.get(identity)
        if token is None:
            number = counters.get(span.label, 0) + 1
            # Girdide zaten "[TCKN_1]" gibi bir ifade varsa o numarayı atla.
            while f"[{span.label}_{number}]" in text:
                number += 1
            counters[span.label] = number
            token = f"[{span.label}_{number}]"
            tokens[identity] = token
            mapping[token] = text[span.start:span.end]
            counts[span.label] = counts.get(span.label, 0) + 1

        parts.append(text[cursor:span.start])
        parts.append(token)
        cursor = span.end

    parts.append(text[cursor:])
    warnings = _special_category_warnings(text)

    return MaskResult(
        masked_text="".join(parts),
        mapping=mapping,
        counts=counts,
        total_masked=len(mapping),
        risk_level=_risk_level(counts, bool(warnings)),
        elapsed_ms=round((time.perf_counter() - started) * 1000, 3),
        has_special_category=bool(warnings),
        special_category_warnings=warnings,
    )


def unmask_text(text: str, mapping: Dict[str, str]) -> str:
    """Yalnızca mapping'deki kodlarla BİREBİR eşleşen ifadeleri geri çevirir.

    "[tckn_1]" veya "[TCKN_ 1]" gibi bozulmuş ve bilinmeyen kodlara dokunulmaz.
    Tek geçişte çalışır: geri konan bir değer tekrar yorumlanmaz.
    """
    if not mapping:
        return text
    pattern = re.compile("|".join(map(re.escape, mapping)))
    return pattern.sub(lambda m: mapping[m.group()], text)


# ---------------------------------------------------------------------------
# Demo (tüm veriler uydurmadır)
# ---------------------------------------------------------------------------
if __name__ == "__main__":
    SAMPLES = {
        "Müşteri iade talebi": (
            "Merhaba, ben Ayşe Yılmaz. 4521 numaralı siparişimdeki ürün hasarlı geldi.\n"
            "Ödemeyi 4111 1111 1111 1111 numaralı kartla yapmıştım; iadeyi\n"
            "TR00 0001 2345 6789 0123 4567 89 IBAN'ıma da gönderebilirsiniz.\n"
            "TCKN: 10000000146, telefon: 0500 123 45 67, e-posta: ayse.yilmaz@example.com\n"
            "Ulaşamazsanız yine 0500 123 45 67 numarasına mesaj bırakın. Ayşe Yılmaz"
        ),
        "Hasta notu": (
            "Hasta: Mehmet Demir, TCKN 12345678950. Dr. Zeynep Kaya tarafından görüldü.\n"
            "Boğaz ağrısı şikayeti var, bir hafta sonra kontrol önerildi.\n"
            "Yakını Elif Hanım'a +90 (500) 765-43-21 numarasından ulaşılabilir."
        ),
    }

    for title, original in SAMPLES.items():
        result = mask_text(original)
        # Gerçek bir LLM çağrısı yerine maskeli metni kullanan sahte cevap.
        fake_reply = "Kaydınız alındı. Özet:\n" + result.masked_text
        restored = unmask_text(fake_reply, result.mapping)

        print(f"\n{'=' * 72}\n{title}\n{'=' * 72}")
        print("\n--- Maskeli metin (LLM'e gidecek olan) ---")
        print(result.masked_text)
        print("\n--- Eşleşmeler (yalnızca yerelde kalır) ---")
        for token, value in result.mapping.items():
            print(f"  {token:<14} -> {value}")
        print(f"\nSayılar : {result.counts}")
        print(f"Toplam  : {result.total_masked}")
        print(f"Risk    : {result.risk_level}")
        print(f"Süre    : {result.elapsed_ms} ms")
        print(f"Uyarılar: {result.special_category_warnings}")

        assert unmask_text(result.masked_text, result.mapping) == original
        print("\n--- Geri açılmış LLM cevabı ---")
        print(restored)